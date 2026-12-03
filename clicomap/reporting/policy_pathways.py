"""Timeline views and portable reports, derived from the same frozen ledger."""
from copy import deepcopy
import csv
from html import escape
import io,json
import math
from clicomap.planning.documents import fingerprint
from clicomap.planning.pathway_service import fiscal_schema

def tables(doc):
    schema=fiscal_schema(doc['request'])
    quantity_labels={'road_rental':'분진흡입차_임차일','road_extra':'기존차량_추가운행일'}
    annual={}
    for m in doc['monthly']:
        year=m['month'][:4];row=annual.setdefault(year,dict(연도=year,가용예산_원=0.,설치지출_원=0.,운영지출_원=0.,합계지출_원=0.,기말잔액_원=0.,누적불용_원=0.))
        for name,key in [('가용예산_원','budget_krw'),('설치지출_원','installation_krw'),('운영지출_원','operation_krw'),('합계지출_원','spend_krw')]:row[name]+=m[key]
        row['기말잔액_원']=m['cash_krw'];row['누적불용_원']=m['expired_krw']
        for pid,q in m['new_units'].items():
            label=quantity_labels.get(pid,pid+'_신규대수')
            row[label]=row.get(label,0)+q
    effects=[dict(물질=s,누적최소_kg=v['low_kg'] if v['low_kg'] is not None else '전체 판정 보류',누적최대_kg=v['high_kg'] if v['high_kg'] is not None else '전체 판정 보류',확보부분최소_kg=v['known_component_low_kg'],추가근거필요=', '.join(v['unknown_policies']) or '입력 범위 연결') for s,v in doc['totals'].items()]
    timeline=[dict(월=m['month'],가용예산_원=m['budget_krw'],설치지출_원=m['installation_krw'],운영지출_원=m['operation_krw'],기말잔액_원=m['cash_krw'],**{quantity_labels.get(p,p+'_신규대수'):q for p,q in m['new_units'].items()},**{s+'_누적kg':v if v is not None else '추가 근거 필요' for s,v in m['cumulative_low_kg'].items()}) for m in doc['monthly']]
    timing=[dict(정책=p['name'],준비개월=p['lead_months'],효과지연개월=p['lag_months'],상승시간상수개월=p['ramp_months'],상승함수만90퍼센트_준공후월=p['lag_months']+max(0,math.ceil(p['ramp_months']*math.log(10))-1),수명개월=p['life_months'],구분='상승함수의 이론상 시점. 가동률·저하·계절·보장거리·실측 성과와 별도') for p in doc['request']['policies']]
    out={'연차별 재정·설치 원장':list(annual.values()),'9종 공동 배출 변화':effects,'월별 실행·효과':timeline,'효과 발생 시점':timing,'시점별 목표':deepcopy(doc['targets']),'성과 분기':deepcopy(doc['branch_events'])}
    if any(row['kind']=='yearly' for row in doc['targets']):
        from clicomap.planning.policy_pathways import target_window

        labels={'pass':'조건 충족','fail':'목표 미달','unknown_effect':'효과 근거 필요'}
        out['사업연차별 감축 목표']=[dict(사업연차=window.stop//12,시작=doc['monthly'][window.start]['month'],
            종료=doc['monthly'][window.stop-1]['month'],물질=row['species'],목표_kg=row['minimum_kg'],
            최소감축_kg=row['value_kg'],부족_kg=row['gap_kg'],상태=labels[row['status']])
            for row in doc['targets'] if row['kind']=='yearly' for window in (target_window(row),)]
    if windows:=doc['request']['provenance'].get('support_windows'):
        out['신규 지원 가능 월과 기존 가동']=[dict(
            정책=p['name'],월=m['month'],
            신규지원=('확정 실적' if t<doc['request']['frozen_months'] else '가능' if m['month'] in windows[p['id']]['months'] else '중단'),
            발주상한=p['capacity'][t],발주=m['new_units'][p['id']],기존과준공분_가동률=p['duty'][t])
            for p in doc['request']['policies'] if p['id'] in windows for t,m in enumerate(doc['monthly'])]
    if doc.get('schema')==5:
        names={p['id']:p['name'] for p in doc['request']['policies']}
        scoped=[dict(정책=names[x['policy']],적용={'existing':'기존 설치분','committed':'확정 발주분','new':'신규 발주분'}[x['kind']],발주시작=x['from_order_month'] or '계획 이전 준공',발주종료=x['through_order_month'] or '기존 설치분',대수=x['quantity'],효과지연개월=x['lag_months'],상승시간상수개월=x['ramp_months'],상승함수만90퍼센트_준공후월=x['lag_months']+max(0,math.ceil(x['ramp_months']*math.log(10))-1),근거=x['basis']) for x in doc['cohort_response_ledger']]
        out['발주 시점별 효과 조건']=scoped
        out['효과 발생 시점']=scoped
    if schema>=2:
        clock=[m['month'] for m in doc['monthly']];names={p['id']:p['name'] for p in doc['request']['policies']}
        out['정책별 지출 상한']=[dict(정책=names[x['policy']],시작=clock[x['from_month']],종료=clock[x['through_month']],상한_원=x['ceiling_krw'],지출_원=x['spend_krw'],잔여한도_원=x['remaining_krw'],판정='충족' if x['status']=='pass' else '초과',근거=x['basis']) for x in doc['policy_spend_limits']]
        out['운영비 구성']=[dict(월=m['month'],고정관리_원=m['fixed_operation_krw'],가동비례_원=m['variable_operation_krw'],운영합계_원=m['operation_krw']) for m in doc['monthly']]
    if schema>=3:
        funds=[]
        for f in doc['request']['funds']:
            rows=[x for x in doc['fund_ledger'] if x['fund']==f['id']]
            funds.append(dict(계정=f['name'],지급가능정책=names[f['policy']] if f['policy'] else '모든 후보',입력교부_원=sum(f['grants_krw']),분기반영교부_원=sum(x['grant_krw'] for x in rows),지급_원=sum(x['payment_krw'] for x in rows),기말잔액_원=rows[-1]['cash_krw'],불용_원=sum(x['expired_krw'] for x in rows),소멸월=', '.join(clock[t] for t in f['expiry_months']) or '평가 기간 내 소멸 없음',근거=f['basis']))
            if schema==4:
                funds[-1]['지급가능정책']=', '.join(names[p] for p in doc['request']['financing']['eligibility'][f['id']])
        out['재원 계정']=funds
        out['계정별 월 원장']=[dict(계정=x['name'],월=x['month'],교부_원=x['grant_krw'],지급_원=x['payment_krw'],기말잔액_원=x['cash_krw'],당월불용_원=x['expired_krw']) for x in doc['fund_ledger']]
        out['미지급 필요비용']=[dict(월=x['month'],필요비용_원=x['spend_krw'],미지급_원=x['unfunded_spend_krw']) for x in doc['monthly'] if x['unfunded_spend_krw']>.01]
        if not out['미지급 필요비용']:out['미지급 필요비용']=[dict(월='전체 평가기간',필요비용_원=doc['nominal_spend_krw'],미지급_원=0.)]
    if schema==4:
        from clicomap.planning.financing_contracts import is_payment_rule

        source_names={f['id']:f['name'] for f in doc['request']['funds']}
        components={'capex':'설치비','variable_opex':'가동 비례 운영비','fixed_opex':'고정 관리비'}
        rules=doc['request']['financing']['matching']
        out['의무 매칭 검토']=[dict(조건=x['rule']+1,정책=', '.join(names[p] for p in x['policies']),비용=', '.join(components[c] for c in x['components']),
            시작=clock[x['from_month']],종료=clock[x['through_month']],필요지출_원=x['required_cost_krw'],지급_원=x['payment_krw'],미지급_원=x['unpaid_krw'],
            요구비율=' / '.join(source_names[f]+f' {v:.1%}' for f,v in x['shares'].items()),재원별지급=' / '.join(source_names[f]+f' {v:,.2f}원' for f,v in x['payments'].items()),
            판정={'pass':'입력 비율 충족','not_applicable_zero_cost':'적용 지출 없음','unpaid_required_cost':'필요비용 미지급','share_mismatch':'분담 불일치'}[x['status']]) for x in doc['matching_ledger'] if not is_payment_rule(rules[x['rule']])]
        assigned=[x for x in doc['matching_ledger'] if is_payment_rule(rules[x['rule']])]
        if assigned:
            payment_rows=[]
            for x in assigned:
                for fid,fraction in x['shares'].items():
                    required=x['required_cost_krw']*fraction
                    paid=x['payments'][fid]
                    row=dict(정책=names[x['policies'][0]],비용=components[x['components'][0]],월=clock[x['from_month']],
                             계정=source_names[fid],필요비용_원=required,지급_원=paid,미지급_원=max(0.,required-paid),
                             근거=rules[x['rule']]['basis'])
                    if len(x['shares'])>1:row['분담률_퍼센트']=fraction*100
                    payment_rows.append(row)
            out['지정 지급처 검토']=payment_rows
        out['최소 집행 검토']=[dict(재원=source_names.get(x['fund'],'모든 재원'),시작=clock[x['from_month']],종료=clock[x['through_month']],최소지급_원=x['minimum_krw'],
            모형상지급_원=x['payment_krw'],부족액_원=x['shortfall_krw'],판정='충족' if x['status']=='pass' else '부족',근거=x['basis']) for x in doc['minimum_spend_ledger']]
        out['비용별 재원 지급']=[dict(재원=source_names[x['fund']],정책=names[x['policy']],비용=components[x['component']],월=clock[x['month']],지급_원=x['payment_krw'],구분=x['basis']) for x in doc['allocation_ledger']]
    from .pathway_payment_undo import records as payment_undo_records

    if changes:=list(payment_undo_records(doc)):
        out['지급 조건 변경 전후']=changes
    if returned:=doc['request']['provenance'].get('assessment_return',{}).get('operation_slots'):
        from clicomap.assistant.pathway_monthly_edits import current,display_value

        sets=current(doc['request'])
        ledger={row['month']:row for row in doc['monthly']}
        applied=[]
        for slot in returned:
            if not (edit:=sets.get(slot)):
                continue
            original={row['month']:row['old'] for row in edit['changes']}
            daily={row['month']:row for row in edit.get('day_basis',())}
            for month,value in zip(edit['months'],edit['applied'],strict=True):
                row=ledger[month]
                applied.append(dict(조건=edit['label'],월=month,이전입력=display_value(edit['field'],original.get(month,value)),
                                    적용입력=display_value(edit['field'],value),단위=edit.get('unit','%'),
                                    근거=daily.get(month,{}).get('basis','사용자 지정 작업일수' if edit.get('unit')=='일' else '입력한 비율'),
                                    전체정책운영비_원=row['operation_krw'],해당정책발주=row['new_units'][edit['policy']]))
        if applied:
            out['대기 검토에서 반영한 가동·참여 조건']=applied
    return out

def result(doc,question,comparisons=None,comparison_options=None,observation_context=None):
    schema=fiscal_schema(doc['request'])
    goal=doc['request']['goal'];effect=doc['totals'][goal]['low_kg'];status=doc['status'];q=sum(sum(v) for v in doc['orders'].values())
    intro='입력 제약 안에서 실행 가능한 계획을 찾지 못했습니다. 아래 원장은 고정 실적을 유지한 진단안입니다.' if status=='diagnostic_no_feasible_plan' else '지정한 실행 계획에 예산·시공·목표 위반이 있습니다.' if doc['violations'] else '입력한 예산·재고·시공·효과 경우 안의 조건부 실행 계획입니다.'
    if schema==4 and status=='diagnostic_no_feasible_plan':
        intro=('최소 지급 의무 미충족의 진단안입니다. 원래 조건을 충족한 추천안이 아닙니다. '
               if doc['solver'].get('minimum_relaxed') else '입력 조건을 충족한 실행 계획을 확인하지 못했습니다. 아래 원장은 미지급·위반을 확인하는 진단안입니다. ')
    summary=intro+f' 신규 {q:,}대/개소, 평가창 지출 {doc["nominal_spend_krw"]:,.0f}원. '+(f'{goal} 누적 순감축은 입력 경우 중 최소 {effect:,.3f}kg입니다.' if effect is not None else goal+' 전체 효과는 추가 근거가 필요합니다.')
    reference=doc['request']['provenance'].get('sector_reference')
    if reference and goal=='PM10':
        from clicomap.planning.sector_public_reference import screened_candidate

        road=screened_candidate(doc['request'])
        if reference.get('local_review'):
            estimate=f'직접 PM10 감축 추정 {effect:,.2f}kg(공개자료 대용의 작은 결과)' if effect is not None else '직접 PM10 감축 추정에 추가 근거 필요'
            summary=(f'공개자료 기준 산업 여과집진 {q:,}개소 · 사업비 {doc["nominal_spend_krw"]:,.0f}원 · {estimate}. '
                     '도로는 추가 배차·단축 임차 조건을 확인하지 못해 기본 조합에서 보류했습니다. 모형 구현에서 조건부 대안을 확인할 수 있습니다.')
        elif reference.get('road_operations'):
            counts={key:sum(doc['orders'].get(key, [])) for key in ('industry_control','road_rental','road_extra')}
            estimate=f'직접 PM10 감축 추정 {effect:,.2f}kg(비교한 경우 중 최소)' if effect is not None else '직접 PM10 감축 추정에 추가 근거 필요'
            summary=(f'산업 여과집진 {counts["industry_control"]:,}개소 · 기존 차량 추가 {counts["road_extra"]:,}일 · 임차 {counts["road_rental"]:,}일. '
                     f'사업비 {doc["nominal_spend_krw"]:,.0f}원 · {estimate}. 도로 효과와 기존 차량의 운영비는 공개자료를 적용한 대용 추정입니다.')
        else:
            estimate=f'직접 PM10 감축 대용 추정 {effect:,.2f}kg(두 입경비 중 작은 결과)' if effect is not None else '직접 PM10 감축 추정에 추가 근거 필요'
            summary=(f'산업 여과집진 {q:,}개소 · 사업비 {doc["nominal_spend_krw"]:,.0f}원 · {estimate}. '
                     f'도로 청소차 구매는 보류했습니다. {road["reason"]}. 산업 비용에는 확인한 여과포 교체비만 운영비로 반영했습니다.')
    exclusions=doc['request']['provenance'].get('conversation_scope_exclusions',[])
    labels={'earmark':'정책별 용도 지정 예산','shared_source':'공통 배출원 중복'}
    excluded_note='원문의 '+', '.join(labels.get(key,key) for key in exclusions)+' 조건은 충족 판정에서 제외한 별도 검토입니다.' if exclusions else ''
    if excluded_note:summary=excluded_note+' '+summary
    if doc['request']['provenance'].get('support_windows'):
        summary+=' 지원 중단 월에는 신규 발주가 없고, 이미 준공한 시설에는 기존 가동률을 적용합니다.'
    if yearly:=[row for row in doc['targets'] if row['kind']=='yearly']:
        summary+=f" 사업 시작 월부터 12개월씩 합산한 연차별 목표 {len(yearly)}건 중 {sum(row['status']=='pass' for row in yearly)}건을 충족했습니다."
    metrics=[dict(label='평가창 지출',value=doc['nominal_spend_krw'],unit='원',basis=doc['request']['cost_scope']),dict(label='할인 지출',value=doc['discounted_spend_krw'],unit='원',basis='입력 연 할인율을 월 지출시점에 적용'),dict(label='평가창 밖 관리비 참고',value=doc['tail_operation_krw'],unit='원',basis='마지막 단가·가동률 연장 가정')]
    if returned:=doc['request']['provenance'].get('assessment_return'):
        focus=[]
        for species in returned['pollutants']:
            item=doc['totals'][species]
            if (amount:=item['low_kg']) is None:
                focus.append(species+' 감축량은 효과 자료 필요')
                continue
            focus.append(f'{species} {amount:,.3f}kg')
            metrics.append(dict(label=species+' 누적 최소 순감축',value=amount,unit='kg',basis='지정한 효과 경우 중 최소'))
        if focus:
            summary='요청한 물질의 누적 순감축 · '+', '.join(focus)+'. '+summary
    if schema>=3:
        metrics.extend([dict(label='계정에서 지급하지 못한 필요비용',value=doc['unpaid_expense_krw'],unit='원',basis='입력 계정의 용도·교부 시점·소멸 제약에 따른 재원 부족'),dict(label='평가 말 계정 잔액',value=doc['monthly'][-1]['cash_krw'],unit='원',basis='모형상 잔액 · 다른 정책에 묶인 재원을 포함하며 실제 회계 관측 아님')])
    inputs=[dict(label='대상 지역·기간',value=doc['request']['region_name']+' / '+doc['request']['start']+'부터 '+str(doc['request']['months'])+'개월',unit='',basis='입력한 정책 적용 범위. 지역 입력만으로 현장 계수 확보를 뜻하지 않음',source='사용자 확인 계획')]+[dict(label=p['name'],value='준비 '+str(p['lead_months'])+'개월 / 효과지연 '+str(p['lag_months'])+'개월 / 상승 시간상수 '+str(p['ramp_months'])+'개월 / 수명 '+str(p['life_months'])+'개월',unit='',basis=p['effect_basis'],source=p['cost_basis']) for p in doc['request']['policies']]
    for p in doc['request']['policies']:
        road_day=reference and p['id'] in reference.get('road_operations',{}).get('candidates',{})
        unit='작업일당' if road_day else '대·개소당'
        opex_label=' / 작업일 운영 ' if road_day else ' / 월 운영 '
        value='설치 '+str(min(p['capex_krw']))+'~'+str(max(p['capex_krw']))+'원'+opex_label+str(min(p['opex_krw']))+'~'+str(max(p['opex_krw']))+'원'
        inputs.append(dict(label=p['name']+' 월별 단가 범위',value=value,unit=unit,basis='최종 계획표 값. 변경한 값은 사용자 시나리오이며 공개 기본 단가와 다를 수 있음',source='월별 입력 원장'))
    if schema>=2:
        inputs.extend(dict(label=p['name']+' 고정·변동 운영비',value='대당 월 고정 '+str(min(p['fixed_opex_krw']))+'~'+str(max(p['fixed_opex_krw']))+'원 / 가동 비례 단가 '+str(min(p['opex_krw']))+'~'+str(max(p['opex_krw']))+'원',unit='대·개소당',basis='고정비는 가동률0이어도 준공 후 수명 내에 부과. 입력하지 않은 고정비0원은 가정이며 비용 누락 위험이 남음.',source=p['cost_basis']) for p in doc['request']['policies'])
    inputs.extend(dict(label='대화에서 확인한 미래 가정',value=value,unit='',basis='사용자 선택 시나리오·실측 아님',source='대화 및 월별 입력 원장')
                  for value in doc['request']['provenance'].get('conversation_assumptions',[]))
    if schema==4:
        from clicomap.planning.financing_contracts import is_payment_rule

        for rule in doc['request']['financing']['matching']:
            label='지정 지급처 적용 범위' if is_payment_rule(rule) else '의무 매칭 적용 범위'
            inputs.append(dict(label=label,value=str(rule['policies'])+' / '+str(rule['components'])+' / '+rule['timing']+' / '+rule['scope']+' / '+rule['cost_basis'],unit='',basis=rule['basis'],source='확인한 재정 시나리오 · 법령·회계 실측 검증 아님'))
        inputs.append(dict(label='설치비 지급 시점',value='발주 월 지급',unit='',basis='기존 코호트 비용 시계의 검토 가정. 준공 후 정산·차입 미포함',source='비용 모델'))
    if excluded_note:inputs.append(dict(label='이번 충족 판정에서 제외한 원문 조건',value=excluded_note,unit='',basis='사용자가 선택한 별도 계산 범위 · 원래 제약 충족 아님',source='대화에서 명시한 범위 변경'))
    tabs=tables(doc)
    if changes:=tabs.get('지급 조건 변경 전후'):
        summary=f'지급 조건을 변경한 항목 {len(changes)}건의 전후 비율과 재원별 지급액을 확인할 수 있습니다. '+summary
    if assigned:=tabs.get('지정 지급처 검토'):
        paid=math.fsum(row['지급_원'] for row in assigned)
        gap=math.fsum(row['미지급_원'] for row in assigned)
        summary=f'지급처를 지정한 비용 중 모형상 지급 {paid:,.0f}원 · 미지급 {gap:,.0f}원. '+summary
    if reference:
        tabs['국내 공개 근거와 적용 범위']=[dict(정책=row['policy'],항목=row['item'],구분=row['classification'],값=row['value'],
                                               모형_반영=row['use'],출처=' / '.join(source['url'] for source in row['sources']))
                                            for row in reference['entries']]
    if doc.get('schema')==5:
        summary+=' 기존 설비의 효과 조건을 유지하고 신규 발주 시점별 지연·상승 조건을 적용했습니다.'
        for row in inputs:
            if row['label'] in {p['name'] for p in doc['request']['policies']}:row['label']+=' · 기본·기존 설치분'
        inputs.extend(dict(label=x['정책']+' · '+x['적용'],value=x['발주시작']+'~'+x['발주종료']+' / 지연 '+str(x['효과지연개월'])+'개월 / 상승 시간상수 '+str(x['상승시간상수개월'])+'개월',unit='',basis=x['근거'],source='발주 시점별 사용자 효과 시나리오 · 현장 실측 아님') for x in tabs['발주 시점별 효과 조건'])
    if comparisons:
        all_plans=[dict(name='현재 입력 계획',basis='원래 입력 조건',document=doc),*comparisons]
        labels={'conditional_plan':'입력 조건 충족','specified_plan_violates_constraints':'입력 제약 위반','diagnostic_no_feasible_plan':'실행 불가·진단'}
        tabs['실행 경로·민감도 비교']=[dict(비교안=x['name'],변경가정=x['basis'],상태=labels[x['document']['status']],지출_원=x['document']['nominal_spend_krw'],할인지출_원=x['document']['discounted_spend_krw'],목표물질=goal,누적최소_kg=x['document']['totals'][goal]['low_kg'] if x['document']['totals'][goal]['low_kg'] is not None else '추가 근거 필요') for x in all_plans]
    if observation_context is not None:
        from clicomap.planning.municipal_context import validate as validate_context
        validate_context(observation_context,doc['request']['region'])
        tabs['지역의 과거 관측']=[dict(월=x['month'],PM2_5_평균=x['pm25'],유효일=x['valid_days'],기대일=x['expected_days']) for x in observation_context['monthly']]
    adapter=deepcopy(doc['request'])
    if comparison_options:adapter['comparisons']=deepcopy(comparison_options)
    r=dict(kind='pathway',title='기간별 정책 실행계획과 비용·효과 경로',summary=summary,metrics=metrics,rows=tabs['월별 실행·효과'],inputs=inputs,document=doc,
      limitations=[*doc['conditions'],*([excluded_note] if excluded_note else [])],curve=[],tables=tabs,adapter_request=dict(fields={'pathway_request':adapter},question=question,today=doc['request']['start']+'-01'),model_version=doc['model'])
    if comparisons:r.update(comparison_documents=deepcopy(comparisons),comparison_options=deepcopy(comparison_options))
    if observation_context is not None:r['observation_context']=deepcopy(observation_context)
    r['seal']=fingerprint(r);return r

def validate_result(r):
    from clicomap.planning.pathway_service import validate
    validate(r['document']);plain=deepcopy(r);seal=plain.pop('seal',None)
    comparisons=r.get('comparison_documents');options=r.get('comparison_options');context=r.get('observation_context')
    if comparisons:
        from clicomap.planning.pathway_comparison import requests
        expected=requests(r['document']['request'],options)
        if len(expected)!=len(comparisons):raise ValueError('실행 경로 비교 개수가 다릅니다.')
        for e,x in zip(expected,comparisons):
            if {k:x[k] for k in ('id','name','basis')}!={k:e[k] for k in ('id','name','basis')} or x['document']['request']!=e['request']:raise ValueError('비교안의 조건·재원 변경이 다릅니다.')
            validate(x['document'])
    if fingerprint(plain)!=seal or result(r['document'],r['adapter_request']['question'],comparisons,options,context)!=r:raise ValueError('기간별 결과 표시와 입력·원장이 다릅니다.')
    return r

def exports(r):
    validate_result(r);doc=r['document'];tabs=r['tables'];esc=lambda x:escape(str(x),quote=True)
    def table(rows):
        if not rows:return '<p>해당 항목 입력 없음</p>'
        columns=list(rows[0]);return '<table><tr>'+''.join('<th>'+esc(k)+'</th>' for k in columns)+'</tr>'+''.join('<tr>'+''.join('<td>'+esc(row.get(k,''))+'</td>' for k in columns)+'</tr>' for row in rows)+'</table>'
    body='<h1>'+esc(r['title'])+'</h1><p>'+esc(r['summary'])+'</p>'+''.join('<h2>'+esc(name)+'</h2>'+table(rows) for name,rows in tabs.items())
    if doc['request']['mode']=='min_cost':
        body+='<p>최소비용 기준은 연 할인율 '+esc(f"{doc['request']['discount_rate']:.1%}")+'를 적용한 평가창 내 현재가치 지출입니다. 공공지원금/사업비 범위와 평가창 밖 관리비를 구분합니다.</p>'
    body+='<h2>입력과 근거</h2>'+table(r['inputs'])+'<h2>제약 위반·진단</h2>'+table(doc['violations'])+'<h2>해석 범위</h2><ul>'+''.join('<li>'+esc(s)+'</li>' for s in r['limitations'])+'</ul>'
    if r.get('observation_context') is not None:
        ctx=r['observation_context'];body+='<h2>과거 관측의 해석과 출처</h2><p>'+esc(ctx['reason'])+'</p><ul>'+''.join('<li>'+esc(s)+'</li>' for s in ctx['notes'])+'</ul><p>'+esc(ctx['source'])+'</p>'
    payload=json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False);body+='<details><summary>재현 입력·월별 원장</summary><pre>'+esc(payload)+'</pre></details>'
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><title>'+esc(r['title'])+'</title><style>body{max-width:1250px;margin:40px auto;font:14px/1.7 system-ui;padding:24px;color:#183c40}table{border-collapse:collapse;width:100%}td,th{border:1px solid #dbe6e5;padding:8px;text-align:left}th{background:#eaf5f1}pre{white-space:pre-wrap}</style>'+body+'</html>'
    buf=io.StringIO(newline='');rows=tabs['월별 실행·효과'];writer=csv.DictWriter(buf,fieldnames=list(rows[0]));writer.writeheader()
    # Formula-looking strings are data, including uploaded policy IDs.
    safe=lambda v:"'"+v if isinstance(v,str) and v[:1] in '=+-@' else v
    writer.writerows({k:safe(v) for k,v in row.items()} for row in rows)
    return dict(html=html,csv=buf.getvalue().encode('utf-8-sig'),json=payload)
