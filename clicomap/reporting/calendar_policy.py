"""One source of calendar-board and portable-report values; no model recomputation."""
import csv
from html import escape
import io
import json
from calendar import monthrange
from datetime import date
from math import fsum
from urllib.parse import urlsplit

from clicomap.scenarios.emission_inventory import SPECIES
from .policy_portfolio import number,KINDS

STATUS={'pass':'조건 내 충족','fail':'미충족','unknown':'근거 확인 필요','not_set':'미설정'}
SHAPES={'national_monthly':'전국2025 가정용 월별 비중 전용','uniform_daily':'연간 연료의 일별 균등 사용 가정'}
FISCAL_MODELS={'earmarked_calendar_policy_v1','inventory_calendar_policy_v1','feasibility_calendar_policy_v1'}


def has_inventory(doc):return 'inventory_fuel_facts' in doc.get('source_snapshot',{})


def selected(doc):return next((p for p in doc['candidates'] if p['id']==doc['display_plan_id']),None)


def boiler_winter_comparison(doc):
    """Compare the first winter subset of the sealed boiler activity ledger with the whole window."""
    units=doc['unit_response']
    clock=units['calendar']
    months=[r for r in clock['rows'] if r['month'] in (12,1,2)]
    def winter_year(row):return row['year']-(row['month']!=12)
    winter=min(map(winter_year,months))
    winter_rows=[row for row in months if winter_year(row)==winter]
    start=max(date.fromisoformat(clock['start']),date(winter,12,1))
    end=min(date.fromisoformat(clock['end']),date(winter+1,2,monthrange(winter+1,2)[1]))
    quantity=selected(doc)['quantities'][1]
    table=[]
    for shape,column,total_key,label in (('national_monthly','seasonal_reference_gas_m3','seasonal_gas_m3','전국 월별 비중'),
                                         ('uniform_daily','uniform_reference_gas_m3','uniform_gas_m3','일별 균등')):
        winter_gas=fsum(row[column] for row in winter_rows)
        year_gas=clock[total_key]
        for row in units['boiler_detail']:
            if row['activity_shape']==shape:
                annual=row['reduction_kg']*quantity
                table.append({'물질':row['pollutant'],'연료분포':label,'겨울_시작':start.isoformat(),'겨울_종료':end.isoformat(),
                              '겨울_대당_기준연료_m3':winter_gas,'연간_대당_기준연료_m3':year_gas,
                              '겨울_감축_kg':annual*winter_gas/year_gas if year_gas else 0.,'연간_감축_kg':annual})
    return table


def adverse_effects(doc):
    """Derive display warnings from the sealed plan; unknowns are not zero."""
    p=selected(doc)
    if p is None:return []
    rows=[]
    for species in SPECIES:
        low=p['minimum_reductions'].get(species);high=p['maximum_reductions'].get(species)
        if low is None or high is None or low>=-1e-12:continue
        rows.append(dict(물질=species,범위='모든 설정 경우' if high < -1e-12 else '일부 설정 경우',
            최대_증가_kg=-low*1000,최소_증가_kg=-high*1000 if high < -1e-12 else 0,
            근거='직접 배출의 조건부 계산 · 실제 현장·농도 변화 아님'))
    return rows


def summary(doc):
    if doc.get('model')=='feasibility_calendar_policy_v1':
        p=selected(doc)
        if p is not None:
            text='입력 조건을 만족하는 조건부 대표안은 '+p['name']+'이며 공공지원 예약액은 '+number(p['public_cost_krw']/10000)+'만원입니다. 가능한 모든 구성이나 전체 정책의 최적안은 아닙니다. '
        elif doc['status']=='required_effect_unknown':text='일부 후보의 필수 효과가 없어 조건 충족 가능성을 판정할 수 없습니다. 미평가 효과는 0이 아닙니다. '
        else:text='평가한 후보와 입력된 상한·가정 아래에서는 조건을 만족하는 안을 찾지 못했습니다. 다른 정책 전체가 불가능하다는 뜻은 아닙니다. '
        if doc['unassessed_actions']:text+='미평가 후보의 가능성은 확인 전입니다. '
        if has_inventory(doc):text+='SOx·VOC·NH3는 별도 동의한 공통 연료계수 대용 시나리오입니다. '
        return text+'실제 관내 적격 물량·재원과 현장 효과 및 전체 사업비는 확인 전입니다.'
    if doc.get('model') in FISCAL_MODELS:
        from .fiscal_ledger import summary as fiscal_summary
        text=fiscal_summary(doc)
        if doc.get('model')=='inventory_calendar_policy_v1':text+=' SOx·VOC·NH3는 별도로 동의한 공통 연료계수의 대용 시나리오이며 해당 가구·장치의 전후 실측 효과가 아닙니다.'
        return text
    p=selected(doc);r=doc['request']
    if p is None:return ('필수 물질의 효과 근거가 부족해 판정을 보류합니다. 미평가 물질을0으로 두지 않습니다.' if doc['status']=='required_effect_unknown' else '선언한 예산·물량·목표와 연결 후보 범위에서는 조건을 만족하는 안을 찾지 못했습니다. 다른 정책 전체가 불가능하다는 뜻은 아닙니다.')
    label={'fixed_effect':'지정한 실행안','min_cost':'계수 확보 후보 안의 최소 지원규모 안','max_reduction':'예산 안의 조건부 우선안'}[r['mode']]
    text=label+'은 '+p['name']+'이며 지원예약액은 '+number(p['public_cost_krw']/10000)+'만원입니다. '
    failed=[k for k,v in p['constraint_flags'].items() if v=='fail']
    if failed:text+='입력한 '+', '.join({'budget':'예산','quantity':'물량 상한','mix':'조합 제한','targets':'물질 목표'}[k] for k in failed)+'을 충족하지 않습니다. '
    if doc.get('complete_menu_optimal') is False:text+='필수 효과가 미평가인 후보는 산정에서 제외되어 전체 연결 후보의 최적해는 확인 전입니다. '
    return text+'평가창 '+r['start']+'~'+r['end']+'의 준비 시차·계절별 연료 이용을 반영한 조건부 계산입니다. 현재 관내 지원자격·재고·시공 가능성과 실제 전체 사업비는 확인 전입니다.'


def plans(doc):
    rows=[dict(대안=p['name'],구성=KINDS[p['kind']],버스_대=p['quantities'][0],보일러_대=p['quantities'][1],공공지원예약액_원=p['public_cost_krw'],
        예산=STATUS[p['constraint_flags']['budget']],물량상한=STATUS[p['constraint_flags']['quantity']],물질목표=STATUS[p['constraint_flags']['targets']],
        표시안=p['id']==doc['display_plan_id'],실행적격='현재 현장 확인 전') for p in doc['candidates']]
    if doc.get('model') in FISCAL_MODELS:
        from .fiscal_ledger import supplement_plans
        rows=supplement_plans(doc,rows)
        if doc.get('model')=='feasibility_calendar_policy_v1':
            for p,row in zip(doc['candidates'],rows):
                row['결과역할']='조건부 가능 대표안' if p['id'] in doc['feasible_plan_ids'] else '기준안' if p['kind']=='baseline' else '비교 대안'
        return rows
    return rows


def effects(doc):
    rows=[dict(대안=p['name'],물질=s,최소경우_순감축_t=p['minimum_reductions'][s],최대경우_순감축_t=p['maximum_reductions'][s],
        상태='추가 효과 근거 필요' if p['minimum_reductions'][s] is None else '조건부 증가' if p['minimum_reductions'][s]<0 else '조건부 산정',
        기준='월별 이용 분포·고정속도 경우의 대조 · 통계적 신뢰구간 아님') for p in doc['candidates'] for s in SPECIES]
    if has_inventory(doc):
        for p in doc['candidates']:
            for row in (r for r in rows if r['대안']==p['name']):
                s=row['물질'];boiler=p['quantities'][1]>0;vehicle=p['quantities'][0]>0
                row['근거구분']='추가 실행 없음의 기준안' if p['kind']=='baseline' else '보일러 CAPSS공통연료 대용 · 차량 효과 미확보' if s in ('SOx','VOC','NH3') and boiler and vehicle else 'CAPSS공통연료 대용 시나리오 · 전후 실측 아님' if s in ('SOx','VOC','NH3') and boiler else '질량 효과 근거 미확보' if p['minimum_reductions'][s] is None else '차량 속도·열화·시험기준 또는 보일러 실험계수 전용'
    return rows


def inventory_components(doc):
    if not has_inventory(doc):return []
    return [dict(물질=row['pollutant'],연료분포=SHAPES[row['activity_shape']],기본계수_kg_천m3=row['factor_kg_per_1000m3'],
        대당_기준_kg=row['reference_kg'],대당_대안_kg=row['scenario_kg'],대당_순감축_kg=row['reduction_kg'],
        방지처리효율_가정=0,근거='주거용 기타/LNG · CAPSS편람VII 표2-5 · PDF54쪽',
        구분='같은 열서비스·전후 같은 연료계수·부피 기준 일치 가정 · 실제 장치 전후 실측 아님') for row in doc['inventory_proxy_components']]


def energy(doc):
    from . import public_heating_rates as public

    request=doc['request']
    sealed_rate=doc['source_snapshot'].get('public_gas_rate')
    result=[]
    for plan in doc['candidates']:
        for shape,v in plan['energy_by_shape'].items():
            price=request['gas_price_krw_m3']
            saved=v['variable_cost_reduction_krw']
            basis=v['price_basis']
            if price is None:
                if not plan['quantities'][1]:
                    price=saved='보일러 실행 없음'
                elif v.get('monthly_costs'):
                    price=number(sealed_rate['krw_per_mj'])+'원/MJ × 월별 공급열량'
                    saved=round(saved)
                elif 'variable_cost_reduction_range_krw' in v:
                    price='~'.join(number(rate) for rate in sealed_rate['krw_per_nm3_range'])
                    saved='~'.join(number(round(value)) for value in v['variable_cost_reduction_range_krw'])
                elif public.available(request):
                    price='~'.join(number(rate) for rate in public.RATE_PER_NM3)
                    saved='~'.join(number(round(value)) for value in public.cost_range(v['gas_reduction_m3']))
                    basis=public.BASIS
                else:
                    price='지역 주택용 단가 필요'
                    saved='단가를 입력하면 산정'
            result.append(dict(대안=plan['name'],연료분포=SHAPES[shape],기준_가스_m3=v['reference_gas_m3'],
                대안_가스_m3=v['policy_gas_m3'],절감_가스_m3=v['gas_reduction_m3'],
                연료_변동비절감_원=saved,단가_원_m3=price,비용범위=basis))
    return result


def public_rate_sources(doc):
    from . import public_heating_rates as public

    if sealed_rate:=doc['source_snapshot'].get('public_gas_rate'):
        if any('variable_cost_reduction_range_krw' in values or values.get('monthly_costs')
               for plan in doc['candidates'] for values in plan['energy_by_shape'].values()):
            return tuple((source['title'],source['url']) for source in sealed_rate['sources'])
        return ()
    return public.SOURCES if public.available(doc['request']) and any(p['quantities'][1] for p in doc['candidates']) else ()


def targets(doc):
    p=selected(doc)
    rows=[dict(물질=s,최소목표_t=v,계산_최소경우_t=None if p is None else p['minimum_reductions'][s],
        판정='판정 보류' if p is None or p['minimum_reductions'][s] is None else '설계 조건 내 충족' if p['minimum_reductions'][s]>=v-1e-12 else '미충족') for s,v in doc['request']['minimum_tonnes'].items()]
    if doc.get('model') in FISCAL_MODELS:
        for row in rows:row['부족량_t']=None if row['계산_최소경우_t'] is None else max(0,row['최소목표_t']-row['계산_최소경우_t'])
    return rows


def present_review(review):
    from .municipal_brief import validate
    validate(review);doc=review['result']['document'];r=doc['request']
    purpose={'fixed_effect':'지정 실행량의 효과','min_cost':'목표의 필요 지원규모','max_reduction':'예산 안의 실행 조합','feasibility':'조건을 만족하는 대표 가능안'}[r['mode']]
    from .fiscal_ledger import funds
    board=dict(title=r['region_name']+' · '+purpose,purpose=purpose,best=selected(doc),summary=review['result']['summary'],plans=plans(doc),effects=effects(doc),funds=funds(doc),adverse_effects=adverse_effects(doc),
        targets=targets(doc),energy=energy(doc),monthly=doc['unit_response']['monthly_unit_activity'],record_id=review['result']['seal'][:12])
    if has_inventory(doc):board['inventory_components']=inventory_components(doc)
    return board


def _render(result,history,packet,trace=None):
    from . import public_heating_rates as public

    doc=result['document'];r=doc['request'];esc=lambda v:escape(str(v),quote=True)
    def table(rows):
        if not rows:return '<p>설정한 항목 없음</p>'
        keys=list(rows[0])
        def cell(v):
            if v is None:return '미입력·추가 근거 필요'
            if type(v) is bool:return '예' if v else '아니오'
            return json.dumps(v,ensure_ascii=False,sort_keys=True) if isinstance(v,(dict,list)) else str(v)
        return '<div class="scroll"><table><tr>'+''.join('<th>'+esc(k)+'</th>' for k in keys)+'</tr>'+''.join('<tr>'+''.join('<td>'+esc(cell(row.get(k)))+'</td>' for k in keys)+'</tr>' for row in rows)+'</table></div>'
    section=lambda title,body:'<section><h2>'+esc(title)+'</h2>'+body+'</section>'
    from .portfolio_evidence import cost_components,diagnostics,components
    body=section('실제 평가 일정과 실행 대안',table(plans(doc)))
    if seasonal:=result.get('tables',{}).get('겨울·첫 12개월 감축'):
        body+=section('겨울·첫 12개월 감축',table(seasonal))
    if adverse_effects(doc):body+=section('함께 확인할 물질 증가 · 조건부 계산',table(adverse_effects(doc)))
    if doc.get('model') in FISCAL_MODELS:
        from .fiscal_ledger import funds
        body+=section('목적별 재원 한도·사용예약액·부족액',table(funds(doc)))
    body+=section('물질별 목표와9종 공동 배출 변화',table(targets(doc))+table(effects(doc)))
    if has_inventory(doc):body+=section('별도 동의한 CAPSS공통 연료계수의 대용 시나리오',table(inventory_components(doc)))
    body+=section('연료량·변동비 절감 · 공공지원금과 별도',table(energy(doc)))
    if rates:=public_rate_sources(doc):
        body+=section('주택용 변동비 참고 근거',''.join(f'<p><a href="{esc(url)}">{esc(title)}</a></p>' for title,url in rates))
    if rows:=result.get('tables',{}).get('월별 공급열량과 연료비'):
        body+=section('월별 공급열량과 연료비',table(rows))
    body+=section('월별 대당 활동량 · 측정값이 아닌 계산',table(doc['unit_response']['monthly_unit_activity']))
    body+=section('비용의 부담주체와 공개 지원표 범위',table(cost_components(doc)))
    body+=section('알려진 부분 효과·추가 근거',table(components(doc))+table(diagnostics(doc)))
    body+=section('입력·자료·가정',table(result['inputs']))
    body+=section('적용 범위와 한계','<ul>'+''.join('<li>'+esc(x)+'</li>' for x in result['limitations'])+'</ul>')
    if trace:body+=section('원문 해석과 계산 전달',table(trace['rows']))
    if history:body+=section('과거 PM2.5 관측 · 이번 정책효과와 별도',table([dict(월=m['month'],PM25_ug_m3=m['pm25'],유효일=m['valid_days'],달력일=m['expected_days']) for m in history['monthly']])+'<p>'+esc(history['reason'])+'</p>'+'<p>'+esc(' · '.join(history['notes']))+'</p>')
    sources=[*doc['source_snapshot']['catalog']['sources'],doc['source_snapshot']['profile']['source']]
    if has_inventory(doc):sources.append(doc['source_snapshot']['inventory_fuel_facts']['source'])
    body+=section('공개 출처와 자료 해시',''.join('<p><a href="'+esc(s['url'])+'">'+esc(s['title'])+'</a><br>SHA256 '+esc(s['sha256'])+'</p>' for s in sources if urlsplit(s['url']).scheme in ('http','https')))
    payload=json.dumps(packet,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False)
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>실제 일정의 정책 검토</title><style>body{max-width:1440px;margin:30px auto;padding:0 24px;font:14px/1.7 system-ui;background:#f3f6f8;color:#182f3c}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}section{background:white;border:1px solid #d6e0e6;border-top:3px solid #247eaa;padding:18px;min-width:0}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;font-size:11px}td,th{padding:7px;border-bottom:1px solid #d6e0e6;text-align:left}pre,p{overflow-wrap:anywhere}pre{white-space:pre-wrap}@media(max-width:780px){.grid{grid-template-columns:1fr}}@media print{.grid{display:block}section{break-inside:avoid}}</style><h1>'+esc(r['region_name'])+' · 실제 일정의 정책 검토</h1><p>'+esc(result['summary'])+'</p><main class="grid">'+body+'</main><details><summary>전체 재현 기록</summary><pre>'+esc(payload)+'</pre></details></html>'
    buf=io.StringIO(newline='');writer=csv.writer(buf);writer.writerow(['구분','안','정책','물질','지표','값','단위','근거'])
    def emit(values):writer.writerow([json.dumps({'text':v},ensure_ascii=False) if isinstance(v,str) else json.dumps(v,ensure_ascii=False,sort_keys=True) if isinstance(v,(dict,list)) else v for v in values])
    for row in adverse_effects(doc):emit(['공동물질 증가 주의',selected(doc)['name'],'',row['물질'],row['범위'],row['최대_증가_kg'],'kg',row['근거']])
    for p in doc['candidates']:
        emit(['실행안',p['name'],'','','지원예약액',p['public_cost_krw'],'원','일회 반영 · 실제 총사업비 아님'])
        for item in p.get('resource_ledger',[]):
            for key in ('limit','amount','gap'):emit(['목적별 재원',p['name'],'','',item['id']+' '+key,item[key],'원','입력한 한도와 지원예약액의 별도 판정 · 실제 잔여 재원 확인 전'])
        for a,q in zip(doc['unit_response']['actions'],p['quantities']):emit(['실행 대수',p['name'],a['name'],'','대수',q,'대',a['capacity_basis']])
        for case,values in p['scenario_effects_kg'].items():
            for s,v in values.items():emit(['공동 배출 변화',p['name'],'',s,case,'효과 근거 필요' if v is None else v,'kg','공개 계수·활동 가정의 계산 · 미평가 물질은0 아님'])
        for shape,v in p['energy_by_shape'].items():
            for key,unit in [('reference_gas_m3','m³'),('policy_gas_m3','m³'),('gas_reduction_m3','m³'),('variable_cost_reduction_krw','원')]:emit(['연료량·변동비',p['name'],'','',SHAPES[shape]+' '+key,v[key],unit,v['price_basis']])
            if rates and p['quantities'][1]:
                if v.get('monthly_costs'):
                    for row in v['monthly_costs']:
                        emit(['월별 공급열량 적용 절감액',p['name'],'','',SHAPES[shape]+' '+row['month'],
                              row['savings_krw'],'원',v['price_basis']])
                    continue
                if 'variable_cost_reduction_range_krw' in v:
                    low,high=v['variable_cost_reduction_range_krw']
                    basis=v['price_basis']
                else:
                    low,high=public.cost_range(v['gas_reduction_m3'])
                    basis=public.BASIS
                for label,value in [('하단',low),('상단',high)]:
                    emit(['공시단가 고정 가정 변동비',p['name'],'','',SHAPES[shape]+' '+label,value,'원',
                          basis+' · '+', '.join(url for _,url in rates)])
    for row in doc['unit_response']['monthly_unit_activity']:emit(['월별 대당 활동','','','',str(row['year'])+'-'+str(row['month']),row,'','계산 활동량 · 관내 실측 아님'])
    for row in result.get('tables',{}).get('겨울·첫 12개월 감축',[]):
        for title,key in (('겨울','겨울_감축_kg'),('첫 12개월','연간_감축_kg')):
            emit(['겨울·첫 12개월 감축',selected(doc)['name'],'보일러',row['물질'],title,row[key],'kg',row['연료분포']])
    if has_inventory(doc):
        for row in doc['inventory_proxy_components']:
            for key,unit in [('factor_kg_per_1000m3','kg/1000m³ LNG'),('reference_kg','kg'),('scenario_kg','kg'),('reduction_kg','kg')]:
                emit(['CAPSS 연료 대용 시나리오','대당',doc['unit_response']['actions'][1]['name'],row['pollutant'],row['activity_shape']+' '+key,row[key],unit,'전후 같은 계수·인벤토리 부피 기준·추가 방지처리0 가정 · 현장 전후 효과 아님'])
    for item in result['inputs']:emit(['입력·가정','','','',item['label'],item['value'],item['unit'],item['basis']+'; '+item['source']])
    if history:
        for m in history['monthly']:emit(['과거 관측·정책효과 아님',r['region_name'],'','PM2.5',m['month'],m['pm25'],'µg/m³',f"유효{m['valid_days']}/{m['expected_days']}일"])
    content=buf.getvalue().encode('utf-8-sig')
    if trace:
        from clicomap.assistant.interpretation import append_csv
        content=append_csv(content,trace)
    return dict(html=html,csv=content,json=payload)


def exports_result(result):
    from clicomap.assistant.conversation_models import validate_result
    validate_result(result);return _render(result,None,result)


def exports_review(review):
    from .municipal_brief import validate
    validate(review);return _render(review['result'],review['observations'],review,review.get('interpretation'))
